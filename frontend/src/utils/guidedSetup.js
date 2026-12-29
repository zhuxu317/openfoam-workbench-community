import { locale } from '../i18n/index.js'

export function setupText(english, chinese) {
  return locale.value === 'zh-CN' ? chinese : english
}

export const setupSectionFor = Object.freeze({
  solver_physics: 'physics',
  regions_interfaces: 'regions_interfaces',
  numerics: 'numerics',
  ic_defaults: 'initial',
})

export function setupEntryLabel(section) {
  return {
    physics: setupText('Configure physics', '配置物理模型'),
    regions_interfaces: setupText('Review regions and interfaces', '检查区域与接口'),
    numerics: setupText('Configure numerics', '配置数值设置'),
    initial: setupText('Configure initial conditions', '配置初始条件'),
  }[section] || ''
}

export function setupSectionTitle(section) {
  return {
    physics: setupText('Physics', '物理模型'),
    regions_interfaces: setupText('Regions & Interfaces', '区域与接口'),
    numerics: setupText('Numerics', '数值设置'),
    initial: setupText('Initial Conditions', '初始条件'),
  }[section] || ''
}

const actions = {
  flow: ['Flow & turbulence', '流动与湍流',
    'Help pick flow and turbulence settings. Ask for flow regime and wall treatment. Read saved inputs and wait for my confirmation.',
    '根据已保存的算例，询问流态和壁面处理，并建议流动及湍流设置。先和我确认方案。'],
  thermal: ['Heat & materials', '传热与材料',
    'Help define heat transfer and material properties by region. Ask what exchanges heat and where. Wait for my confirmation.',
    '按区域确认传热方式、材料物性和热交换位置。读取已有设置，先和我确认方案。'],
  other: ['Additional models', '其他物理模型',
    'Check solver compatibility for any extra models. Ask what physics is needed and which fields it adds. Wait for my confirmation.',
    '确认想加入的物理模型、所需字段及求解器兼容性。先和我确认方案。'],
  phases: ['Phases & interface physics', '相与界面物理',
    'Help define phases and interface physics. Ask about properties, phase fractions and surface tension. Wait for my confirmation.',
    '询问各相的物性、初始相分数和表面张力，建议界面模型。先和我确认方案。'],
  combustion: ['Combustion & radiation', '燃烧与辐射',
    'Help choose combustion and radiation models. Ask about fuel, chemistry and heat loss. Wait for my confirmation.',
    '询问燃料、反应机理和热损失，建议燃烧与辐射模型。先和我确认方案。'],
  structure: ['Solid mechanics', '固体力学',
    'Help define structural materials, motion, loads and constraints. Check the saved solid case and wait for my confirmation.',
    '检查已保存的结构算例，询问材料、位移、载荷和约束。先和我确认方案。'],
  regions: ['Identify regions', '识别区域',
    'Compare saved geometry, mesh and region names. Ask whether the case needs one domain or separate fluid and solid regions.',
    '检查已保存的几何、网格和区域，询问需要单一区域还是分开的流体与固体区域。先确认划分。'],
  interface: ['Set up an interface', '设置接口',
    'Ask which patches to pair and whether they need heat transfer, AMI, periodicity or loads. Check saved mesh before proposing.',
    '询问要配对的面和接口用途，例如传热、AMI、周期或载荷传递。核对已有网格，先确认方案。'],
  time: ['Time & output', '时间与输出',
    'Read the saved run controls. Ask about steady or transient operation, end condition and output frequency before proposing changes.',
    '读取当前控制设置，询问稳态或瞬态、终止条件及输出频率。先和我确认修改方案。'],
  schemes: ['Discretization', '离散格式',
    'Review saved schemes by region and field. Ask about stability and accuracy needs, then propose changes for confirmation.',
    '按区域和字段检查现有离散格式，询问稳定性和精度需求。先和我确认修改方案。'],
  controls: ['Solver controls', '求解控制',
    'Inspect saved algorithms and tolerances. Ask about convergence targets and propose solver controls for confirmation.',
    '检查当前算法与容差，询问希望达到的收敛目标。先和我确认求解控制方案。'],
  uniform: ['Uniform fields', '均匀场',
    'Inspect required fields by region. Ask for uniform starting values and units, or suggest defaults for confirmation.',
    '检查各区域的必需字段，询问均匀初值及单位，也可给出建议值供我确认。'],
  restart: ['Initialize from an existing solution', '从已有结果初始化',
    'Ask for source Case, time, regions and fields. For a coarse mesh, check mapping and boundary compatibility before proposing.',
    '询问源算例、时间、区域和字段。若从粗网格初始化，检查映射和边界兼容性，先确认方案。'],
}

const template = {
  flow: ['Incompressible or compressible flow', '不可压缩或可压缩流动',
    'Fluid properties, laminar or turbulence model, and wall treatment.', '流体物性、层流或湍流模型、壁面处理。'],
  thermal: ['Heat transfer', '传热',
    'Specify thermal properties and distinguish fluid and solid regions for conjugate heat transfer.', '指定热物性，有共轭传热时区分流体和固体区域。'],
  other: ['Model compatibility', '模型兼容性',
    'Check required fields and supported models for the bound solver and OpenFOAM version.', '按绑定的求解器和 OpenFOAM 版本检查模型支持及所需字段。'],
  phases: ['Free-surface or multiphase flow', '自由液面或多相流',
    'Phase properties, volume fractions and surface tension where applicable.', '各相物性、体积分数及适用的表面张力。'],
  combustion: ['Reacting flow', '反应流',
    'Fuel and oxidizer, chemistry, combustion model, and radiative heat exchange.', '燃料与氧化剂、化学反应、燃烧模型和辐射传热。'],
  structure: ['Structural response', '结构响应',
    'Material law, displacement constraints and surface loads.', '材料本构、位移约束和表面载荷。'],
  single: ['Single fluid region', '单一流体区域',
    'Use existing boundary patches for inlet, outlet and walls.', '利用已有边界面设置入口、出口和壁面。'],
  multi: ['Conjugate heat transfer', '共轭传热',
    'Assign fluid and solid volumes, then pair thermal patches and check heat balance.', '划分流体与固体体积，配对传热面并检查热量平衡。'],
  interface: ['Cyclic, AMI or fluid–structure interface', '周期、AMI 或流固接口',
    'Identify both sides and check the mesh, motion or field mapping for the chosen interface.', '确定两侧面组，检查对应网格、运动或场量映射。'],
  steady: ['Steady run', '稳态计算',
    'Choose convergence criteria and how often to write fields.', '设置收敛标准和场量写出频率。'],
  transient: ['Transient run', '瞬态计算',
    'Choose an end time, a time step or Courant limit, and output cadence.', '设置终止时间、时间步长或 Courant 限制，以及写出频率。'],
  schemes: ['Per-field schemes and tolerances', '按字段设置格式及容差',
    'Review convection schemes, linear solver tolerances and the SIMPLE/PIMPLE algorithm where applicable.', '检查对流离散、线性求解容差以及适用的 SIMPLE/PIMPLE 算法。'],
  uniform: ['Uniform start', '均匀场启动',
    'Set internal fields and units for each region. Use separate values for boundary conditions.', '为各区域指定内部场初值和单位，边界条件单独设置。'],
  restart: ['Restart or map a coarse solution', '重启或映射粗网格结果',
    'Choose source Case, saved time, fields and regions. Check compatible meshes or mapping before changing inputs.', '指定源算例、已保存时刻、字段和区域，修改输入前检查网格兼容性或映射。'],
  local: ['Localized values', '局部初值',
    'Define a specific zone, field and value to seed a phase or a temperature distribution.', '按指定区域、字段和值初始化相分布或温度分布。'],
}

export function setupTasks(section, application) {
  const solid = /^(solids?4foam|solid|elastic)/i.test(application)
  const thermal = /(cht|buoyant|fire|heat|thermal)/i.test(application)
  const reacting = /(fire|react|combust|chem|spray|engine)/i.test(application)
  const multiphase = /(^(inter|twoPhase|multiPhase|cavitating|driftFlux)|VOF|EulerFoam)/i.test(application)
  if (section === 'physics') {
    const physics = solid ? ['structure', 'thermal'] : ['flow', 'thermal']
    if (multiphase) physics.push('phases')
    if (reacting) physics.push('combustion')
    physics.push('other')
    const examples = thermal || solid ? ['thermal', ...physics.filter(id => id !== 'thermal')] : physics
    return { actionIds: physics, templateIds: examples }
  }
  return {
    regions_interfaces: { actionIds: ['regions', 'interface'], templateIds: ['single', 'multi', 'interface'] },
    numerics: { actionIds: ['time', 'schemes', 'controls'], templateIds: ['steady', 'transient', 'schemes'] },
    initial: { actionIds: ['uniform', 'restart'], templateIds: ['uniform', 'restart', 'local'] },
  }[section]
}

export function setupActionRows(section, ids) {
  const kind = { physics: 'solver', regions_interfaces: 'geometry', numerics: 'solver', initial: 'initial' }[section]
  return ids.map(id => {
    const [label, translated, prompt, translatedPrompt] = actions[id]
    return {
      id: `setup-${section}-${id}`,
      label: setupText(label, translated),
      prompt: setupText(prompt, translatedPrompt),
      kind,
      source: setupSectionTitle(section),
      details: { setup_task: id, section },
    }
  })
}

export function physicsGroups() {
  return setupActionRows('physics', ['flow', 'thermal', 'other'])
}

export function setupTemplateRows(ids) {
  return ids.map(id => {
    const [label, translated, detail, translatedDetail] = template[id]
    return { id, label: setupText(label, translated), detail: setupText(detail, translatedDetail) }
  })
}
