const $ = id => document.getElementById(id)
let zh = new URLSearchParams(location.search).get('lang') === 'zh-CN'
const t = (en, cn) => zh ? cn : en
const cases = {
  boxes: () => [
    t('Carton fire','纸箱火灾'), 'FM FireFOAM · burningBoxesSuppression',
    t('Place sprinklers and point monitors','布置喷头与点监测器'),
    t('Pick a point on the drawing or enter X, Y and Z in metres. Select a marker to move it.','在图中点选位置，或输入以米为单位的 X、Y、Z。选中已有标记可以移动它。'),
    [t('Open Templates → FM carton fire to inspect the four original boxes.','在模板中选择「FM 纸箱火灾」，查看四个原始纸箱。'),
     t('Compare the two views. The dashed cross marks the original cone injector at (0, 0, 3) m.','切换两个视图。虚线十字标出原始锥形注射器 (0, 0, 3) m。'),
     t('Export the layout and attach the JSON to Codex for review. Keep it with your design notes.','导出布局，将 JSON 附给 Codex 审阅，并保留在设计记录中。')],
    t('Compare my layout in metres with the four box envelopes and constant/coneInjectionDict. Identify overlaps and missing device or sampling parameters. Leave all Case files unchanged.','核对以米为单位的布点、四个纸箱和 constant/coneInjectionDict。列出重叠位置和缺失的喷头或采样参数。保持算例文件不变。'),
    t('Layout only. The original FM snapshot stays intact. The JSON is a design note. No spray model, monitor dictionary, mesh or solver is activated.','仅做空间布置，保留原始 FM 输入。JSON 是设计记录，不启用喷雾模型、不写监测字典、不生成网格或求解。')
  ],
  rotor: () => [
    'Rotor 37', 'FreeCAD → STEP → Workbench',
    t('Build a compressor passage','构建压气机单流道'),
    t('Rotate the seven reconstructed sections below. The separate local macro builds a solid in FreeCAD and exports the fluid volume.','旋转下方七个重建截面。独立的本地宏在 FreeCAD 建立实体并导出流体域。'),
    [t('In the source checkout, follow scripts/rotor37/README.md. Use a fresh output directory on the prepared Mac.','在源码目录中按 scripts/rotor37/README.md 配置 Mac，选择新的输出目录。'),
     t('The visible macro creates Sections → Loft → Passage → Blade → Fluid. Review each step in FreeCAD.','在 FreeCAD 逐步确认 Sections → Loft → Passage → Blade → Fluid。'),
     t('Confirm the STEP import in the terminal. Inspect the revision, SHA-256, volume and nine faces in exchange.json.','在终端确认导入 STEP，核对 exchange.json 中的版本、SHA-256、体积和九个面。')],
    t('Check the local Mac prerequisites in scripts/rotor37/README.md. In a new directory run pilot.py with --visible --guided --cad-only. Let me confirm each step. Show the imported geometry and exchange.json. Stop before meshing.','先按 scripts/rotor37/README.md 检查本机 Mac 环境。在新目录运行 pilot.py，使用 --visible --guided --cad-only，让我逐步确认。展示导入的几何和 exchange.json。不要划网格或求解。'),
    t('Profile preview from NASA TP-1337 reconstruction. The drawing runs offline. The separate Mac macro requires FreeCAD. No compressor performance claim.','截面来自 NASA TP-1337 重建。此图可离线查看，实际建模另需 Mac 上的 FreeCAD。未验证压气机性能。')
  ],
  francis: () => [
    'Francis-99', t('Native OpenFOAM import','OpenFOAM 原生导入'),
    t('Inspect a turbine case','检查水轮机算例'),
    t('Zoom into a schematic runner. Import your own mesh to inspect actual faces.','放大转轮示意图。导入自己的网格后可核对真实边界面。'),
    [t('Use Templates → Francis-99 turbine. Supply an extracted native case on the Workbench host.','在模板选择 Francis-99 水轮机，提供 Workbench 主机上已解压的原生算例。'),
     t('Inspect the operating point and source version. Import a new copy with inputs and mesh.','检查工况及来源版本，将输入与网格导入独立副本。'),
     t('Review the patches, rotating interfaces, start time and available fields. Keep failed checks visible.','审查边界、旋转接口、起算时间和现有场，保留网格检查失败记录。')],
    t('Inspect the Francis-99 source I provide. Confirm the destination before importing. Show runner patches and list any missing restart fields or interface issues. Stop before solving.','检查我提供的 Francis-99 源算例，确认目标后导入。显示转轮边界，列出缺失的续算场和接口问题，求解前停止。'),
    t('Supply the original case separately. Check the imported mesh before solving.','须另备源算例。求解前先检查导入的网格。')
  ],
  channel: () => [
    t('Channel flow','通道流'), 'OpenCFD v2206 · pimpleFoam',
    t('Set the inlet flow','设置入口流量'),
    t('Explore the uniform inlet for a 300 × 40 × 10 mm water channel.','为 300 × 40 × 10 mm 水通道选择均匀入口速度。'),
    [t('Create Channel flow in Templates. Select Configure environment and inspect stock v2206.','从模板创建通道流，打开配置环境并检查原版 v2206。'),
     t('Review the six faces and 24 × 12 × 2 divisions. Confirm the installation before native preparation.','查看六个面和 24 × 12 × 2 的划分。先确认安装绑定，再准备原生输入。'),
     t('Preview changes to the draft. Review each mesh and solver action separately.','预览草稿变更，分别审查网格和求解操作。')],
    t('Show the inlet and check the flow conversion for this channel. Preview my selected speed without saving or starting a job.','展示入口并核对流量换算，预览所选速度，不保存或启动任务。'),
    t('Q = UA. The 576-cell starter ends at 0.04 s. The separate pressure-drop study uses 6,144 cells and 60 s.','Q = UA。入门模板为 576 个单元、0.04 s。独立压降研究使用 6,144 个单元，计算 60 s。')
  ],
  thermal: () => [
    t('Thermal interface','双层传热'), 'OpenCFD v2306 · chtMultiRegionSimpleFoam',
    t('Check a thermal interface','核对流固界面传热'),
    t('Change the hot wall temperature and compare the two thermal resistances.','调节热壁温度，对比两层热阻。'),
    [t('Create Fluid–solid thermal verification. Confirm the v2306 profile.','创建流固传热验证算例，核对 v2306 环境。'),
     t('Use 350 K and 300 K for the reference run. Review the two 160-cell regions.','参考工况设为 350 K 和 300 K。检查两个各 160 单元的区域。'),
     t('Compare the final interface temperature and signed fluxes on both sides at iteration 1,000.','核对第 1,000 次迭代的界面温度与两侧带符号热流。')],
    t('Explain the two thermal resistances and compare any completed verification with the analytical flux at the same temperatures.','解释两层热阻，将已有验证结果与相同温度下的解析热流对比。'),
    t('One-dimensional steady conduction. Both layers are 10 mm thick. The chart is analytical.','一维稳态导热，两层各厚 10 mm。图中为解析解。')
  ],
  study: () => [
    t('Parameter study','参数研究'), 'OpenCFD v2206 · 3 × 60 s + repeat',
    t('Minimise pressure drop','筛选最小压降工况'),
    t('Set the required outlet flow. Compare three recorded operating points.','设置出口流量下限，对比三个已计算的工况。'),
    [t('Follow docs/engineering/PARAMETER_STUDIES.md to prepare the independent batch.','按 docs/engineering/PARAMETER_STUDIES.md 准备独立批次。'),
     t('Check each input revision, the final 5 s mean and the repeat of DP2.','核对各工况输入版本、最后 5 秒均值与 DP2 的重复计算。'),
     t('In the installed study open Design points → Comparison. Try 0.45, 0.60 and 0.80 L/min.','在已安装的参数研究中打开设计点对比。尝试 0.45、0.60 和 0.80 L/min。')],
    t('For these three points, show the feasible minimum pressure drop and explain any stale or missing results. Do not start new runs.','在三个工况中找出满足约束时压降最小的方案，解释失效或缺失的数据。不要启动新计算。'),
    t('Historical screening results. The study is a separate batch. No grid independence claim.','历史筛选数据。研究批次需另行准备，尚未验证网格无关性。')
  ],
  cooling: () => [
    t('Electronics cooling','电子散热'), 'OpenCFD v2306 · Ventola',
    t('Review a heat sink','查看翅片散热器'),
    t('Explore the plate fins, base and airflow direction.','查看翅片、底座和气流方向。'),
    [t('Create Electronics cooling. Identify the air and aluminium regions.','创建电子散热算例，区分空气和铝区域。'),
     t('Check the heater patch, paired interfaces and flow direction.','核对加热面、耦合界面和流向。'),
     t('Compare reconstructed inputs with the source assumptions before generating a new mesh.','对比重建输入和原始假设后再考虑生成新网格。')],
    t('Show the heat source and coupled interface. Explain what data would be needed to reproduce the energy balance. Inspect only.','展示热源和耦合界面，说明复现能量收支需要哪些数据。只读检查。'),
    t('Design schematic. The template includes inputs only.','结构示意图。模板仅含输入文件。')
  ]
}

const pictures = {francis:'demos/francis.svg', cooling:'demos/cooling.svg'}
let current
function plot(content, id='plot') {
  $('scene').innerHTML = `<svg id="${id}" viewBox="0 0 720 345" role="img" aria-label="${$('title').textContent}">
    <defs><pattern id="grid" width="24" height="24" patternUnits="userSpaceOnUse"><path d="M24 0H0V24" fill="none" stroke="#264257"/></pattern></defs>
    <rect width="720" height="345" fill="url(#grid)"/>${content}</svg>`
}
const txt = (x,y,s,cls='') => `<text x="${x}" y="${y}" class="${cls}" text-anchor="middle">${s}</text>`
function slider(label,min,max,value,step,render) {
  $('tools').innerHTML = `<label>${label} <input id="range" type="range" min="${min}" max="${max}" step="${step}" value="${value}"></label><output id="out"></output>`
  $('range').oninput = () => render(+$('range').value)
  $('range').oninput()
}
function channel() {
  const speed = Number(new URLSearchParams(location.search).get('speed'))
  const initial = speed >= 0.005 && speed <= 0.04 && Number.isInteger(speed * 200) ? speed : 0.02
  slider('U (m/s)',0.005,0.04,initial,0.005,u=>{
    const flow=(u*0.04*0.01*60000).toFixed(2)
    $('out').textContent=`${u.toFixed(3)} m/s → ${flow} L/min`
    const width=u*4500
    const arrows=Array.from({length:5},(_,i)=>`<path d="M108 ${140+i*18}h${width}m-8 -5l8 5-8 5" fill="none" stroke="#75f2dc" stroke-width="2"/>`).join('')
    plot(`<rect x="95" y="126" width="530" height="100" fill="#255775" stroke="#70bcd9"/>
      <path d="M95 126H625M95 226H625" stroke="#bce6f2" stroke-width="4"/>${arrows}`+
      txt(360,94,'300 mm')+txt(480,182,flow+' L/min','value')+txt(360,270,'24 × 12 × 2'))
    $('request').textContent=cases.channel()[5]+' U = '+u.toFixed(3)+' m/s.'
  })
}
function thermal() {
  slider(t('Hot wall (K)','热壁 (K)'),310,400,350,1,hot=>{
    const q=(hot-300)/(.01+.01/.025), wall=hot-q*.01
    $('out').textContent=`${hot} K → ${q.toFixed(5)} W/m²`
    const y=v=>265-(v-300)*2.1
    plot(`<rect x="84" y="35" width="276" height="230" fill="#884630" opacity=".6"/><rect x="360" y="35" width="276" height="230" fill="#226b97" opacity=".6"/>
      <path d="M84 ${y(hot)}L360 ${y(wall)}L636 265" stroke="#ffd28a" stroke-width="4" fill="none"/>
      <circle cx="360" cy="${y(wall)}" r="6" fill="white"/>`+
      txt(360,y(wall)-14,wall.toFixed(5)+' K','value')+txt(110,y(hot)-12,hot+' K')+
      txt(620,248,'300 K')+txt(215,304,t('Solid','固体')+' · 1 W/(m K)')+txt(505,304,t('Air','空气')+' · 0.025 W/(m K)'))
    $('request').textContent=cases.thermal()[5]+` T = ${hot} K / 300 K.`
  })
}
function study() {
  const values=[[.24,.459392],[.48,1.011908],[.72,1.648355]]
  slider(t('Minimum (L/min)','最低流量 (L/min)'),0,.8,.45,.01,q=>{
    const best=values.findIndex(([flow])=>flow>=q)
    $('out').textContent=`${q.toFixed(2)} L/min → `+(best<0?t('No feasible point','无可行工况'):'DP'+(best+1))
    plot(values.map(([flow,dp],i)=>{
      const x=150+i*210,h=dp*120, fill=i===best?'#45d6bd':i<best||best===-1?'#51677a':'#5fabe2'
      return `<rect x="${x-62}" y="${255-h}" width="124" height="${h}" rx="5" fill="${fill}"/>`+
        txt(x,240-h,dp.toFixed(6)+' Pa')+txt(x,288,'DP'+(i+1),'value')+txt(x,317,flow+' L/min')
    }).join(''))
    $('request').textContent=cases.study()[5]+` Q ≥ ${q.toFixed(2)} L/min.`
  })
}
function rotor() {
  slider(t('Rotate','旋转'),-180,180,28,1,angle=>{
    const a=angle*Math.PI/180
    const xy=([x,r,z])=>[360+4.4*((x-20)*Math.cos(a)-z*Math.sin(a)),172-3.5*(r-215)+.76*((x-20)*Math.sin(a)+z*Math.cos(a))]
    const curve=ring=>ring.map(p=>xy(p).map(v=>v.toFixed(2)).join(',')).join(' ')
    const lines=Array.from({length:32},(_,i)=>`<polyline points="${curve(sections.map(s=>s[Math.round(i*s.length/32)]))}" stroke="#48959b" stroke-width="1.25" fill="none"/>`)
    plot(lines.join('')+sections.map(s=>`<polygon stroke="#82f7df" stroke-width="2" fill="#38b7b4" fill-opacity=".26" points="${curve(s)}"/>`).join('')+
      txt(106,45,'7 '+t('sections','个截面'))+txt(593,309,'NASA TP-1337'))
    $('out').textContent=angle+'°'
  })
  $('tools').insertAdjacentHTML('beforeend',`<div class="row"><button id="freecad" aria-pressed="true">FreeCAD</button><button id="fluent" aria-pressed="false">Ansys Fluent Meshing</button></div>`)
  $('tools').insertAdjacentHTML('beforeend',`<div id="handoff">
    <strong>${t('Local command for Codex','Codex 本地命令')}</strong>
    <code>python -B scripts/rotor37/pilot.py "$RUN" --visible --guided --cad-only</code>
    <small>${t('Use an unused directory for $RUN. Confirm in FreeCAD and then in the terminal.','将 $RUN 指向未使用的新目录。先在 FreeCAD 逐步确认，再在终端确认导入。')}</small></div>`)
  $('freecad').onclick=()=>render('rotor')
  $('fluent').onclick=()=>{
    $('fluent').setAttribute('aria-pressed','true')
    $('freecad').setAttribute('aria-pressed','false')
    $('handoff').hidden=true
    $('range').parentElement.style.display='none'
    $('range').disabled=true
    $('out').textContent=t('Separate mesh exchange example','独立网格交换示例')
    $('intro').textContent=t('A separate 16-cell channel illustrates the Fluent file handoff.','用独立的 16 单元通道说明 Fluent 网格文件交接。')
    $('title').textContent=t('Review a Fluent mesh','审查 Fluent 网格')
    $('kicker').textContent='Ansys Fluent Meshing → Workbench → OpenFOAM'
    plot(`<rect x="92" y="97" width="536" height="134" fill="#164c69" stroke="#b8eeff"/>
      <path d="M92 164H628 ${Array.from({length:7},(_,i)=>'M'+(159+i*67)+' 97v134').join(' ')}" stroke="#b8eeff"/>
      <path d="M92 97v134M628 97v134" stroke="#6ce8bc" stroke-width="6"/>`+
      txt(360,67,'walls')+txt(49,169,'inlet')+txt(672,169,'outlet')+txt(360,282,t('16 cells · schematic','16 单元 · 示意图')))
    guide([t('Register the tool under Project environment → External tools. Verify the host, licence and available automation interface independently.','在项目环境的外部工具中注册，分别核实主机、许可和自动化接口。'),
      t('Export a legacy ASCII .msh with known units and register it on the Fluent mesh output.','导出旧版 ASCII .msh，注明长度单位，在 Fluent 网格输出端登记。'),
      t('Preview fluentMeshToFoam and checkMesh in a temporary case. Check scale and patch names before applying.','在临时算例预览 fluentMeshToFoam 与 checkMesh。核对尺度和边界名称后再决定是否应用。')],
      t('Check the registered Fluent host and available automation interface. If unavailable, request my legacy ASCII .msh and units. Review the zones before any mesh conversion or application.','核实 Fluent 主机和可用自动化接口。若不可用，请向我索取旧版 ASCII .msh 和单位。转换和应用网格前先审查分区。'),
      t('The tested path starts from an exported mesh. Automatic Fluent launch has not been verified.','已验证的路径从导出网格开始。尚未验证自动启动 Fluent。'))
  }
}
function picture(key) {
  $('scene').innerHTML=`<img id="photo" src="${pictures[key]}" alt="${$('intro').textContent}">`
  slider(t('Zoom','缩放'),1,2.5,1,.1,n=>{
    $('photo').style.transform='scale('+n+')'
    $('out').textContent=n.toFixed(1)+'×'
  })
  $('tools').insertAdjacentHTML('beforeend','<small>'+(key==='cooling'?t('14 fins · aluminium base','14 个翅片 · 铝底座'):t('Concept sketch · not to scale','转轮示意 · 非等比例'))+'</small>')
}

const points=[]
let selected=null, plan=false, serial=0
function boxes() {
  const sprinkler=t('Sprinkler','喷头'), monitor=t('Monitor','监测点')
  $('tools').innerHTML=`<div class="row"><button id="front">XZ · ${t('Front','正视')}</button><button id="top">XY · ${t('Plan','俯视')}</button>
    <button id="newS">＋ ${sprinkler}</button><button id="newM">＋ ${monitor}</button>
    <button id="export">↓ JSON</button></div>
    <form class="row" id="edit"><select id="kind" aria-label="${t('Type','类型')}"><option value="S">${sprinkler}</option><option value="M">${monitor}</option></select>
    ${['X','Y','Z'].map((a,i)=>`<label>${a}<input id="${a}" type="number" step="any" min="${i===2?0:-1.8}" max="${i===2?3.6:1.8}" required></label>`).join('')}
    <small>m</small><button id="save"></button><button id="remove" type="button">${t('Delete','删除')}</button></form>
    <div id="error" role="status"></div><div id="points"></div>
    <small id="hint"></small>`
  const fields=['X','Y','Z'].map($)
  function edit(row,kind='S') {
    selected=row
    $('kind').value=row?.kind||kind
    const xyz=row?.xyz||(kind==='S'?[0,0,3.2]:[0,0,1.5])
    fields.forEach((f,i)=>f.value=xyz[i])
    draw()
  }
  function draw() {
    $('error').textContent=''
    $('remove').hidden=!selected
    for (const kind of ['S','M']) $('new'+kind).setAttribute('aria-pressed',!selected && $('kind').value===kind)
    $('save').textContent=selected?t('Update','更新'):t('Add','添加')
    $('front').setAttribute('aria-pressed',!plan)
    $('top').setAttribute('aria-pressed',plan)
    $('export').disabled=!points.length
    $('hint').textContent=(selected?t('Click to move ','点击图中位置移动 ')+selected.id:t('Click to add.','点击图中位置添加。'))+
      (plan?t(' Z comes from the form.',' Z 使用输入框的值。'):t(' Y comes from the form.',' Y 使用输入框的值。'))+
      t(' The view is cropped. Positions on or inside a carton are rejected.',' 视图只显示局部。纸箱内部及表面不可布点。')
    const list=points.map(p=>p.id+' '+(p.kind==='S'?sprinkler:monitor)+' ('+p.xyz.join(', ')+')')
    $('request').textContent=cases.boxes()[5]+(list.length?' XYZ (m) '+list.join(' · '):'')
    const project=([x,y,z])=>[360+90*x,plan?172-90*y:334-90*z]
    const rects=[]
    for(const side of [-1,1]) for(const layer of (plan?[0]:[0,1])){
      const [x,y]=project([(side*24-21)*.0254,21*.0254,(48+60*layer)*.0254])
      const w=42*.0254*90
      rects.push(`<rect x="${x}" y="${y}" width="${w}" height="${w}" fill="#b87945" stroke="#ffd19b" stroke-width="2" rx="2"/>
        <path d="M${x+w/2} ${y}v${w}" stroke="#fdd39e" opacity=".4" stroke-width="13"/>`)
    }
    const marks=points.map(({id,kind,xyz})=>{
      const [x,y]=project(xyz), color=kind==='S'?'#65eed0':'#ffce58'
      const shape=kind==='S'?'<path d="M-9 -5H9L0 6Z"/>':'<circle r="6"/>'
      return `<g data-id="${id}" transform="translate(${x},${y})" fill="${color}"><circle r="12" fill="transparent" stroke="${selected?.id===id?'white':'none'}"/>${shape}${txt(24,y<30?18:-6,id)}</g>`
    })
    plot(`<g stroke="#6b8ca6" fill="none" stroke-dasharray="4 5"><path d="M360 10V334M198 10V334H522V10Z"/></g>
      ${rects.join('')}<path d="M349 ${plan?172:64}h22m-11 -11v22" stroke="#fff" stroke-dasharray="4 2" stroke-width="2"/>
      <path d="M32 286h65m-65 0v-65" stroke="#8eb8d4" stroke-width="2"/>
      ${txt(112,291,'X')}${txt(32,207,plan?'Y':'Z')}${txt(85,42,'42″ × 42″')}
      <path d="M582 300h90" stroke="white" stroke-width="3"/>${txt(627,289,'1 m')}
      <path d="M561 41h18l-9 11Z" fill="#65eed0"/><circle cx="570" cy="79" r="6" fill="#ffce58"/>
      ${txt(636,50,sprinkler)}${txt(636,85,monitor)}${marks.join('')}`,'canvas')
    $('points').replaceChildren()
    for(const row of points) {
      const button=document.createElement('button')
      button.textContent=row.id+'  ('+row.xyz.join(', ')+')'
      button.setAttribute('aria-pressed',row===selected)
      button.onclick=()=>edit(row)
      $('points').append(button)
    }
    $('canvas').onclick=e=>{
      const marker=e.target.closest('[data-id]')
      if(marker)return edit(points.find(row=>row.id===marker.dataset.id))
      const p=new DOMPoint(e.clientX,e.clientY).matrixTransform($('canvas').getScreenCTM().inverse())
      if(p.x<198||p.x>522||p.y<10||p.y>334){
        $('error').textContent=t('Choose a point inside the dashed frame.','请选择虚线框内的位置。')
        return
      }
      fields[0].value=((p.x-360)/90).toFixed(3)
      fields[plan?1:2].value=(((plan?172:334)-p.y)/90).toFixed(3)
      $('edit').requestSubmit()
    }
  }
  $('kind').onchange=draw
  $('newS').onclick=()=>edit(null,'S')
  $('newM').onclick=()=>edit(null,'M')
  $('front').onclick=()=>{plan=false;draw()}
  $('top').onclick=()=>{plan=true;draw()}
  $('remove').onclick=()=>{
    if(selected)points.splice(points.indexOf(selected),1)
    edit(null,$('kind').value)
  }
  $('edit').onsubmit=e=>{
    e.preventDefault()
    const xyz=fields.map(f=>f.valueAsNumber),kind=$('kind').value
    const [x,y,z]=xyz.map(Math.abs)
    if(x>=.0762&&x<=1.143&&y<=.5334&&((z>=.1524&&z<=1.2192)||(z>=1.6764&&z<=2.7432))){
      $('error').textContent=t('Point touches a carton. Change X, Y or Z.','位置与纸箱重叠，请调整坐标。')
      return
    }
    if(points.some(r=>r!==selected&&r.xyz.every((v,i)=>v===xyz[i]))){
      $('error').textContent=t('This position is occupied.','此坐标已有标记。')
      return
    }
    const item=selected||{}
    if(!selected)points.push(item)
    if(item.kind!==kind)item.id=kind+(++serial)
    Object.assign(item,{kind,xyz})
    edit(item)
  }
  $('export').onclick=()=>{
    const draft={source:'fm-cartons-tutorial',purpose:'layout_only',unit:'m',axes:['x','y','z'],
      points:points.map(p=>({id:p.id,type:p.kind==='S'?'sprinkler':'monitor',position:p.xyz}))}
    const a=document.createElement('a')
    a.href=URL.createObjectURL(new Blob([JSON.stringify(draft,null,2)],{type:'application/json'}))
    a.download='carton-layout.json'
    a.click()
    setTimeout(()=>URL.revokeObjectURL(a.href),1000)
  }
  edit(selected)
}
function guide(steps,request,limit) {
  $('steps').replaceChildren(...steps.map(s=>{const li=document.createElement('li');li.textContent=s;return li}))
  $('request').textContent=request
  $('limit').textContent=limit
}
function render(key) {
  current=Object.hasOwn(cases,key)?key:'boxes'
  document.documentElement.lang=zh?'zh-CN':'en'
  $('mode').textContent=t('Offline demos · No case writes','离线演示 · 不写入算例')
  $('lang').textContent=zh?'English':'中文'
  $('path').textContent=t('Try it in Workbench','在 Workbench 中操作')
  $('ask').textContent=t('Ask Codex','发给 Codex')
  $('copy').textContent=t('Copy prompt','复制提示词')
  $('cases').innerHTML=Object.entries(cases).map(([k,row],i)=>
    `<a href="#${k}" ${k===current?'aria-current="page"':''}><i>0${i+1}</i>${row()[0]}</a>`).join('')
  const [,kicker,title,intro,...details]=cases[current]()
  $('kicker').textContent=kicker
  $('title').textContent=title
  $('intro').textContent=intro
  guide(...details)
  if(['francis','cooling'].includes(current))picture(current)
  else ({boxes,rotor,channel,thermal,study})[current]()
}
$('copy').onclick=async()=>{
  try{
    await navigator.clipboard.writeText($('request').textContent)
    $('copy').textContent=t('Copied','已复制')
  }catch{
    const range=document.createRange()
    range.selectNodeContents($('request'))
    window.getSelection().removeAllRanges()
    window.getSelection().addRange(range)
    $('copy').textContent=t('Press Ctrl/Cmd+C','请按 Ctrl/Cmd+C')
  }
}
$('lang').onclick=()=>{zh=!zh;render(current)}
window.onhashchange=()=>render(location.hash.slice(1))
render(location.hash.slice(1))
