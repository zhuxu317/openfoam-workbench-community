import * as T from 'three'
import { OrbitControls } from './OrbitControls.js'
import { STLLoader } from './STLLoader.js'

const $ = (id) => document.getElementById(id)
const stages = ['叶型截面', '叶片放样', '单通道', 'CAD 导入', '网格检查', '求解监测', '流场截面']
const views = [
  'FreeCAD · 径向截面',
  'FreeCAD · 叶身放样',
  'FreeCAD · 裁剪叶顶与轮毂',
  'Workbench · STEP 流体域',
  'OpenFOAM · 边界三角面',
  'rhoPimpleFoam · 局部时间步',
  '相对马赫数 · 圆柱展开',
]
const patches = {
  inlet: ['入口', '#109673'],
  outlet: ['出口', '#ca563e'],
  blade: ['叶片', '#2869bb'],
  tip: ['叶顶', '#d88715'],
  hub: ['轮毂', '#607e93'],
  casing: ['机匣', '#8494b7'],
  periodicLow: ['周期 −', '#8656ad'],
  periodicHigh: ['周期 +', '#427c99'],
}
const fixed = (x, n = 2) => (Number.isFinite(x) ? x.toFixed(n) : '—')
const percent = (x) => (Number.isFinite(x) ? fixed(x * 100) + '%' : '—')
async function read(url) {
  const response = await fetch(url, { cache: 'no-store' })
  if (!response.ok) throw new Error(url + ' · HTTP ' + response.status)
  return response.json()
}
function fail(e) {
  $('warning').hidden = false
  $('warning').textContent = '读取失败 · ' + e.message
}
let data,
  index = -1,
  playing = false,
  timer,
  selected = '',
  renderId = 0,
  surface,
  section
let frame = null,
  replayTimer
let renderer, camera, controls, scene, group
const models = new Map()
function draw() {
  if (!renderer || $('stage').hidden) return
  renderer.render(scene, camera)
}
function resize() {
  if (index >= 5) return plot()
  const { clientWidth: w, clientHeight: h } = $('stage')
  if (!w || !h || !renderer) return
  renderer.setSize(w, h, false)
  camera.aspect = w / h
  camera.updateProjectionMatrix()
  draw()
}
function setup() {
  scene = new T.Scene()
  camera = new T.PerspectiveCamera(30, 1, 0.1, 4000)
  renderer = new T.WebGLRenderer({ antialias: true, alpha: true })
  renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2))
  $('stage').appendChild(renderer.domElement)
  controls = new OrbitControls(camera, renderer.domElement)
  controls.addEventListener('change', draw)
  controls.addEventListener('start', pause)
  const light = new T.DirectionalLight('#fff', 2.1)
  light.position.set(3, 6, 4)
  const rim = new T.DirectionalLight('#c2e1ff', 1.5)
  rim.position.set(-2, 0, -3)
  group = new T.Group()
  scene.add(group, light, rim, new T.HemisphereLight(0xffffff, 0xafc3de, 1.7))
  new ResizeObserver(resize).observe($('viewer'))
}
function fit() {
  const bounds = new T.Box3().setFromObject(group)
  if (bounds.isEmpty()) return
  const center = bounds.getCenter(new T.Vector3())
  const direction = index < 2 ? [1.25, 0.72, 1.1] : [0.78, 0.68, 1.45]
  controls.target.copy(center)
  camera.position.copy(center).add(new T.Vector3(...direction).normalize().multiplyScalar(300))
  controls.update()
  const rotated = new T.Box3()
  const inverse = camera.quaternion.clone().invert()
  for (const o of group.children) {
    const coords = o.geometry.getAttribute('position')
    const point = new T.Vector3()
    for (let i = 0; i < coords.count; i++)
      rotated.expandByPoint(point.fromBufferAttribute(coords, i).sub(center).applyQuaternion(inverse))
  }
  const size = rotated.getSize(new T.Vector3())
  const d = Math.max(size.x / camera.aspect, size.y) * 2.26 + size.z * 0.4
  camera.position.copy(center).addScaledVector(new T.Vector3(...direction).normalize(), d)
  controls.update()
  draw()
}
function paint(geometry, color, opacity = 1, wireframe = false) {
  const options = {
    color,
    transparent: opacity < 1,
    opacity,
    depthWrite: opacity === 1,
    side: T.DoubleSide,
    wireframe,
  }
  const material = wireframe
    ? new T.MeshBasicMaterial(options)
    : new T.MeshStandardMaterial({ ...options, roughness: 0.65 })
  const part = new T.Mesh(geometry, material)
  group.add(part)
}
async function stl(file, scale = 1) {
  if (!models.has(file))
    models.set(
      file,
      new STLLoader().loadAsync(file).then((g) => g.scale(scale, scale, scale)),
    )
  return models.get(file)
}
function clearScene() {
  group.children.forEach((o) => {
    o.material.dispose()
    if (o.geometry.userData.temporary) o.geometry.dispose()
  })
  group.clear()
}
function profiles() {
  for (const pair of data.cad.profiles) {
    for (const [i, list] of pair.entries()) {
      const curve = new T.CatmullRomCurve3(list.map((p) => new T.Vector3(...p)))
      const g = new T.TubeGeometry(curve, 96, 0.24, 6, false)
      g.userData.temporary = true
      paint(g, i ? '#128878' : '#1f61c4')
    }
  }
}
async function sceneFor(step) {
  const id = ++renderId
  if (!renderer || step >= 5) return
  resize()
  const meshes = []
  if (step === 1) meshes.push([await stl('Loft.stl'), '#699ed3', 0.78])
  if (step === 2) {
    meshes.push([await stl('Blade.stl'), '#3579bf'])
    meshes.push([await stl('Passage.stl'), '#75adc4', 0.17])
  }
  if (step === 3 && !data.mesh) {
    for (const face of data.exchange.face_ids) meshes.push([await stl(face + '.stl', 1000), '#53a7b1', 0.73])
  } else if (step === 3 || step === 4) {
    if (step === 4) surface ??= await read('surface.json')
    for (const [key, [, color]] of Object.entries(patches)) {
      const opacity = selected
        ? selected === key
          ? 1
          : 0.045
        : key.startsWith('periodic') || key === 'casing'
          ? 0.09
          : 1
      if (step === 3) {
        const ids = data.mesh.workbench_faces[key]
        for (const face of ids) meshes.push([await stl(face + '.stl', 1000), color, opacity])
      } else {
        const g = new T.BufferGeometry()
        g.setAttribute(
          'position',
          new T.Float32BufferAttribute(
            surface.patches[key].flatMap((tri) => tri.flatMap((j) => surface.points[j])),
            3,
          ),
        )
        g.computeVertexNormals()
        g.userData.temporary = true
        meshes.push([g, color, opacity])
        if (opacity === 1) meshes.push([g, '#183558', 0.62, true])
      }
    }
  }
  if (id !== renderId) return
  clearScene()
  if (step <= 1) profiles()
  for (const args of meshes) paint(...args)
  if (!selected) fit()
  draw()
}
function patchLegend() {
  $('legend').innerHTML = ['', ...Object.keys(patches)]
    .map((key) => {
      const name = key ? patches[key][0] : '全部'
      return `<button data-key="${key}" aria-pressed="${selected === key}">${key ? swatch(patches[key][1]) : ''}${name}</button>`
    })
    .join('')
  for (const btn of $('legend').children)
    btn.onclick = () => {
      pause()
      selected = btn.dataset.key
      patchLegend()
      panel()
      sceneFor(index).catch(fail)
    }
}
const swatch = (color) => `<i style="--color:${color}"></i>`
const rows = (list) =>
  '<dl>' + list.map(([k, v]) => `<div><dt>${k}</dt><dd>${v}</dd></div>`).join('') + '</dl>'
const link = (file, label = file) => `<a target="_blank" rel="noopener" href="${file}">${label} ↗</a>`
function panel() {
  const { cad, exchange, mesh, quality, pilot, history, residuals, status } = data
  const last = history?.at(frame ?? -1)
  const n = (frame !== null ? last?.step : Object.keys(residuals?.values || {}).at(-1)) || 0
  const flow = last
    ? [
        [`入口 · 第 ${last.step} 步`, fixed(last.inlet.mass, 4) + ' kg/s'],
        ['出口', fixed(last.outlet.mass, 4) + ' kg/s'],
        ['净质量差', percent(last.imbalance)],
        ['绝对总压比', fixed(last.ratio, 4)],
      ]
    : []
  let title, body, actions
  if (index === 0) {
    title = '叶型从哪里来'
    body =
      rows([
        ['数据表', 'NASA TP-1337'],
        ['径向位置', cad.profiles.length + ' 组'],
        ['原始单位', 'in × 25.4'],
        ['建模单位', 'mm'],
        ['转子叶片', '36 片'],
      ]) +
      '<p>按附录 C 的压力面和吸力面重建各截面。图中为采样点插值，叶身放样使用 FreeCAD 样条曲线。</p>'
    actions = link(cad.source, 'NASA 原始报告')
  } else if (index === 1) {
    title = '生成叶片毛坯'
    body =
      rows([
        ['几何内核', 'FreeCAD ' + cad.version.join('.')],
        ['截面插值', 'B 样条'],
        ['根部与顶部', '延伸后裁剪'],
      ]) + '<p>沿半径放样为一个实体。两端延长至流道外，下一步用轮毂和机匣曲面裁剪。</p>'
    actions = link('Rotor37.FCStd', '下载 FreeCAD 模型')
  } else if (index === 2) {
    title = '扣除叶片实体'
    body =
      rows([
        ['周期角', cad.pitch + '°'],
        ['名义径向间隙', cad.clearance + ' mm'],
        ['轴向范围', '−30 至 85 mm'],
        ['叶片体积', fixed(cad.blade_mm3 / 1000, 3) + ' cm³'],
        ['流体体积', fixed(cad.fluid_mm3 / 1000, 3) + ' cm³'],
      ]) + '<p>浅色区域是单叶道包络。切除深蓝色叶片，保留叶顶和机匣之间的流体。</p>'
    actions = link('Fluid.step', '流体域 STEP') + link('Rotor37.FCStd', 'FCStd')
  } else if (index === 3 && !mesh) {
    title = '核对导入的流体域'
    body = rows([
      ['几何版本', exchange.revision.split('_')[0]],
      ['导入体积', fixed(exchange.mm3 / 1000, 3) + ' cm³'],
      ['CAD 面', exchange.faces],
      ['STEP 文件', cad.sha256 === exchange.step_sha256 ? 'SHA-256 一致' : '校验失败'],
    ])
    actions = link('workspace', '进入 Workbench') + link('exchange.json', '导入记录')
  } else if (index === 3) {
    title = selected ? patches[selected][0] + ' · ' + selected : '导入与核对'
    body =
      rows([
        ['几何版本', exchange.revision.split('_')[0]],
        ['CAD 面 / 边界组', exchange.faces + ' / 8'],
        [
          'STEP 文件',
          cad.sha256 === exchange.step_sha256 && cad.sha256 === mesh.step_sha256
            ? 'SHA-256 一致'
            : '校验失败',
        ],
        ['导入体积', fixed(exchange.mm3 / 1000, 3) + ' cm³'],
      ]) +
      (selected
        ? mesh.workbench_faces[selected].map((face) => `<code class="hash">${face}</code>`).join('')
        : '<p>按面积与质心逐面匹配。点下方边界名称可单独查看，周期面和机匣默认半透明。</p><code class="hash">' +
          cad.sha256 +
          '</code>')
    actions = link('workspace', '进入 Workbench') + link('exchange.json', '导入记录')
  } else if (index === 4) {
    title = selected
      ? patches[selected][0] + ' · ' + mesh.patches[selected].toLocaleString() + ' 面'
      : 'checkMesh 通过'
    body =
      rows([
        ['四面体', mesh.cells.toLocaleString()],
        ['节点', mesh.nodes.toLocaleString()],
        ['周期面配对', mesh.patches.periodicLow.toLocaleString() + ' 对'],
        ['最大非正交角', fixed(quality.nonOrtho) + '°'],
        ['最大偏斜度', fixed(quality.skew, 3)],
        ['体积偏差', percent(Math.abs(mesh.mm3 / mesh.cad_mm3 - 1))],
      ]) + '<p>叶顶局部加密。网格通过拓扑与几何检查，近壁分辨率还需另行验证。</p>'
    actions =
      link('workspace?view=Mesh', '查看网格') +
      link('log.checkMesh', '检查日志') +
      link('mesh.json', '面映射') +
      link('boundary', '边界')
  } else if (index === 5) {
    title = frame !== null ? '历史回放' : status.stage === 'complete' ? '试算结束' : '求解进度'
    $('timeline').hidden = status.stage !== 'complete' || !history?.length
    if (history?.length) {
      $('seek').max = history.length - 1
      $('seek').value = frame ?? history.length - 1
      $('counter').textContent = '第 ' + last.step + ' 步'
    }
    body =
      rows([
        ['迭代步', n + ' / ' + status.iterations],
        ['转速', fixed(pilot.rpm, 1) + ' rpm'],
        ['入口总压 / 总温', '101.325 kPa · 288.15 K'],
        ['出口静压', '120 kPa'],
        ...flow,
      ]) +
      '<em>未确认收敛</em><p>单叶道净流量。' +
      (residuals?.boundT || residuals?.boundP ? '启动过程中触发过温度或压力限值。' : '') +
      '残差采用每一步首次线性求解的初始值。</p>'
    actions =
      link('log.rhoPimpleFoam', '求解日志') +
      link('history.json', '监测值') +
      link('MRFProperties', '旋转设置') +
      link('p', '压力') +
      link('U', '速度')
  } else if (index === 6) {
    title = '第 ' + section.step + ' 步 · 试算场'
    body =
      rows([
        ['圆柱半径', section.radius + ' mm'],
        ['截面马赫数', fixed(section.minimum) + ' – ' + fixed(section.maximum)],
        ...flow,
      ]) +
      '<em>试算值 · 未验证性能</em><p>沿半径等值面切分四面体，显示单元中心的相对马赫数。白色缺口为叶片。总压比采用进出口正向质量通量加权。</p>'
    actions =
      link('workspace?view=Results', '查看三维结果') +
      link('section.json', '截面数据') +
      link('history.json', '监测记录')
  }
  $('heading').textContent = title
  $('body').innerHTML = body
  $('actions').innerHTML = actions
}
function canvasFor(el) {
  const ctx = el.getContext('2d'),
    w = el.clientWidth,
    h = el.clientHeight
  const ratio = Math.min(2, window.devicePixelRatio)
  el.width = w * ratio
  el.height = h * ratio
  ctx.scale(ratio, ratio)
  ctx.font = '11px system-ui'
  return [ctx, w, h]
}
function chart(label, lines, log = false) {
  const div = document.createElement('div')
  div.className = 'chart'
  div.innerHTML =
    '<strong>' +
    label +
    '</strong>' +
    lines.map(([name, color]) => `<span class="key" style="color:${color}">${name}</span>`).join('') +
    '<canvas></canvas>'
  $('charts').appendChild(div)
  const [ctx, w, h] = canvasFor(div.querySelector('canvas'))
  const value = (v) => (log ? Math.log10(Math.max(1e-12, v)) : v)
  const samples = lines
    .flatMap((l) => l[2].map((v) => v[1]))
    .filter(Number.isFinite)
    .map(value)
  if (!samples.length) {
    ctx.fillText('等待写出', 10, 22)
    return
  }
  const hi = log ? Math.ceil(Math.max(...samples)) : Math.max(...samples) + 0.01
  const lo = log ? Math.floor(Math.min(...samples)) : Math.min(...samples) - 0.01
  const stepMax = Math.max(...lines.flatMap((l) => l[2].map((s) => +s[0])))
  const x = (n) => 48 + ((w - 70) * n) / stepMax
  const y = (n) => 9 + ((h - 31) * (hi - n)) / Math.max(1e-12, hi - lo)
  ctx.fillStyle = '#566c83'
  for (const t of [0, 0.5, 1]) {
    const tick = hi + (lo - hi) * t
    ctx.textAlign = 'right'
    ctx.fillText(
      log ? '10^' + fixed(tick, Number.isInteger(tick) ? 0 : 1) : fixed(tick),
      42,
      y(tick) + 3,
    )
    ctx.strokeStyle = '#e3eaf2'
    ctx.beginPath()
    ctx.moveTo(x(0), y(tick))
    ctx.lineTo(x(stepMax), y(tick))
    ctx.stroke()
    ctx.textAlign = 'center'
    ctx.fillText(Math.floor(stepMax * t), x(stepMax * t), h - 4)
  }
  for (const [, color, points] of lines) {
    ctx.strokeStyle = color
    ctx.lineWidth = 1.65
    ctx.beginPath()
    for (const [step, v] of points) if (Number.isFinite(v)) ctx.lineTo(x(step), y(value(v)))
    ctx.stroke()
  }
}
function mach() {
  const [ctx, w, h] = canvasFor($('mach').firstElementChild)
  const colors = ['#203f91', '#267cc5', '#16b1b1', '#9eda9d', '#f9dc76', '#f48a44', '#a42b34']
  const high = Math.ceil(section.maximum * 5) / 5
  const scale = Math.min((w - 56) / 115, (h - 88) / 103)
  const x = (n) => w / 2 + (n - 27.5) * scale
  const y = (n) => (h - 52) / 2 - n * scale
  for (const [v, ...xy] of section.polygons) {
    const f = ((colors.length - 1) * v) / high
    const i = Math.min(colors.length - 2, Math.floor(f))
    ctx.fillStyle = ctx.strokeStyle =
      '#' + new T.Color(colors[i]).lerp(new T.Color(colors[i + 1]), f - i).getHexString()
    ctx.lineWidth = 0.7
    ctx.beginPath()
    for (let j = 0; j < xy.length; j += 2) ctx.lineTo(x(xy[j]), y(xy[j + 1]))
    ctx.closePath()
    ctx.fill()
    ctx.stroke()
  }
  ctx.fillStyle = '#486586'
  ctx.fillText('↑ rθ (mm)', 6, 13)
  ctx.textAlign = 'right'
  ctx.fillText('X (mm) →', w - 3, h - 56)
  const grad = ctx.createLinearGradient(w * 0.15, 0, w * 0.85, 0)
  colors.forEach((color, i) => grad.addColorStop(i / (colors.length - 1), color))
  ctx.fillStyle = grad
  ctx.fillRect(w * 0.15, h - 36, w * 0.7, 10)
  ctx.fillStyle = '#486586'
  ctx.textAlign = 'center'
  for (let i = 0; i <= 4; i++) ctx.fillText(fixed((high * i) / 4), w * (0.15 + (0.7 * i) / 4), h - 8)
}
function plot() {
  if (index === 6 && section) return mach()
  if (index !== 5) return
  const hist = (data.history || []).slice(0, frame === null ? undefined : frame + 1)
  const steps = Object.entries(data.residuals?.values || {}).filter(
    ([step]) => frame === null || Number(step) <= hist.at(-1)?.step,
  )
  $('charts').replaceChildren()
  chart(
    '初始残差',
    [
      ['Ux', '#155cc4'],
      ['p', '#d7601d'],
      ['h', '#118779'],
      ['k', '#8245be'],
    ].map(([k, c]) => [k, c, steps.map(([i, v]) => [i, v[k]])]),
    true,
  )
  chart('净流量 · kg/s', [
    ['入口', '#128268', hist.map((m) => [m.step, m.inlet.mass])],
    ['出口', '#ce5526', hist.map((m) => [m.step, m.outlet.mass])],
  ])
  chart('绝对总压比', [['出口 / 入口', '#155cc4', hist.map((m) => [m.step, m.ratio])]])
}
function pause() {
  clearTimeout(timer)
  stopHistory()
  playing = false
  $('play').textContent = '▶ 逐步回放'
}
function stopHistory() {
  clearInterval(replayTimer)
  replayTimer = null
  $('historyPlay').textContent = '▶ 回看迭代'
}
function playHistory() {
  stopHistory()
  frame = 0
  panel()
  plot()
  $('historyPlay').textContent = 'Ⅱ 暂停'
  replayTimer = setInterval(
    () => {
      if (index !== 5 || ++frame >= data.history.length - 1) {
        stopHistory()
        frame = null
      }
      if (index === 5) {
        panel()
        plot()
      }
    },
    Math.max(130, Math.min(600, 5200 / data.history.length)),
  )
}
function maxIndex() {
  if (data.status.stage === 'complete') return 6
  if (data.residuals) return 5
  if (data.quality) return 4
  if (data.exchange && (data.mesh || data.exchange.face_ids?.length)) return 3
  return data.cad ? 2 : -1
}
function updateButtons() {
  for (const [i, button] of Array.from($('steps').children).entries()) {
    button.disabled = i > maxIndex()
    if (i === index) button.setAttribute('aria-current', 'step')
    else button.removeAttribute('aria-current')
  }
  $('next').disabled = index >= maxIndex()
  $('play').disabled = maxIndex() < 0
}
async function show(i) {
  if (i < 0 || i > maxIndex()) return
  stopHistory()
  frame = null
  $('timeline').hidden = true
  if (i === 6) section ??= await read('section.json')
  index = i
  selected = ''
  $('stage').hidden = $('fit').hidden = $('axis').hidden = $('units').hidden = i >= 5
  $('charts').hidden = i !== 5
  $('mach').hidden = i !== 6
  if (i === 6) $('mach').innerHTML = '<canvas></canvas>'
  $('viewTitle').textContent = views[i]
  updateButtons()
  panel()
  if ((i === 3 && data.mesh) || i === 4) patchLegend()
  else
    $('legend').innerHTML = [
      swatch('#1f61c4') + '压力面 ' + swatch('#128878') + '吸力面',
      '延伸端部用于裁剪 · 拖动旋转，滚轮缩放',
      swatch('#2869bb') + '裁剪后叶片 ' + swatch('#75adc4') + '单通道包络',
      'Workbench 导入面 · 等待核对网格边界',
      '',
      '横轴为迭代步 · 流量与总压比取实际写出时刻',
      'Mᵣₑₗ = |U − Ω × r| / √(γRT) · 单元中心值',
    ][i]
  if (i >= 5) plot()
  await sceneFor(i)
  if (playing) {
    if (i === 5 && data.status.stage === 'complete') playHistory()
    if (i === maxIndex()) pause()
    else timer = setTimeout(() => show(i + 1).catch(fail), i === 5 ? 6200 : 3400)
  }
}
let following = !location.hash
function stopFollowing(event) {
  if (event.target.closest?.('#follow')) return
  following = false
  $('follow').textContent = '跟随进度'
}
document.addEventListener('pointerdown', stopFollowing)
document.addEventListener('keydown', stopFollowing)
$('follow').onclick = () => {
  pause()
  following = !following
  $('follow').textContent = following ? '暂停跟随' : '跟随进度'
  if (following && maxIndex() >= 0) show(maxIndex()).catch(fail)
}
async function refresh() {
  const hadMapping = !!data?.mesh
  data = await read('data')
  $('openCase').hidden = !data.exchange
  const { stage, iterations } = data.status
  const step = Object.keys(data.residuals?.values || {}).at(-1) || 0
  $('state').textContent = {
    waiting: '等待确认',
    stopped: '已停止 · 已保留现有文件',
    cad: '构建几何',
    import: '导入 STEP',
    imported: 'STEP 已核对 · 未划分网格',
    mesh: '划分网格',
    check: '检查网格',
    checked: '网格通过 · 未启动求解',
    solve: `试算中 · ${step} / ${iterations}`,
    complete: `试算结束 · ${step} 步`,
    failed: '任务失败',
    interrupted: '进度中断',
  }[stage]
  $('version').textContent = 'v' + data.version
  const finished = ['imported','complete','checked','failed','interrupted','stopped'].includes(stage)
  const live = data.status.guided && !finished
  $('follow').hidden = !live
  $('follow').textContent = following ? '暂停跟随' : '跟随进度'
  $('review').hidden = stage !== 'waiting'
  $('review').textContent = stage === 'waiting' ? data.status.prompt + ' 在启动终端输入 next 继续，输入 stop 结束。' : ''
  if (stage === 'waiting' && data.status.next_stage === 'mesh' && data.exchange) {
    $('review').textContent += '  已导入 STEP · SHA-256 ' + data.exchange.step_sha256.slice(0, 12)
  }
  if (['failed', 'interrupted'].includes(stage))
    fail(new Error([data.status.failed_at, data.status.reason, '请核对运行日志。'].filter(Boolean).join(' · ')))
  updateButtons()
  if (data.status.guided && following && maxIndex() >= 0 && (index !== maxIndex() || (index === 3 && !hadMapping && data.mesh)))
    await show(maxIndex())
  if (index === -1 && maxIndex() >= 0) {
    const target = ['#profiles', '#loft', '#blade', '#import', '#mesh', '#solve', '#results'].indexOf(
      location.hash,
    )
    await show(target >= 0 && target <= maxIndex() ? target : 0)
  }
  if (index === 5) {
    panel()
    plot()
  }
  if (!finished)
    setTimeout(() => refresh().catch(fail), live ? 1200 : 4500)
}
$('steps').innerHTML = stages
  .map((title, i) => `<button><span>${i + 1}</span>${title}</button>`)
  .join('')
Array.from($('steps').children).forEach(
  (el, i) =>
    (el.onclick = () => {
      pause()
      show(i).catch(fail)
    }),
)
$('play').onclick = () => {
  if (playing) return pause()
  playing = true
  $('play').textContent = 'Ⅱ 暂停回放'
  show(0).catch(fail)
}
$('next').onclick = () => {
  pause()
  show(index + 1).catch(fail)
}
$('fit').onclick = fit
$('seek').oninput = () => {
  pause()
  frame = Number($('seek').value)
  panel()
  plot()
}
$('historyPlay').onclick = () => {
  const active = Boolean(replayTimer)
  pause()
  if (!active) playHistory()
}
try {
  setup()
} catch (e) {
  fail(new Error('本窗口缺少 WebGL。监测与截面仍可查看。'))
}
refresh().catch(fail)
