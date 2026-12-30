// NASA CR-145194, equation 39b. Cosine sampling retains a finite trailing edge.
export function symmetricSection(n=96){
  const upper=Array.from({length:n+1},(_,i)=>{
    const x=(1-Math.cos(i*Math.PI/n))/2
    const y=.6*(.2969*Math.sqrt(x)-.126*x-.3516*x**2+.2843*x**3-.1015*x**4)
    return [Number(x.toFixed(8)),Number(y.toFixed(8))]
  })
  return [...upper.slice().reverse(),...upper.slice(1).map(([x,y])=>[x,-y])]
}

const english=en=>en
export function airfoilPlan(tr=english){
  return {
    title:tr('NACA 0012 · 2D external flow','NACA 0012 · 二维翼型绕流'),
    dimension:'2D',
    parameters:[
      {id:'chord',label:tr('Chord','弦长'),value:1,unit:'m',group:'geometry'},
      {id:'velocity',label:tr('Inlet speed','来流速度'),value:30,unit:'m/s',group:'flow'},
      {id:'alpha',label:tr('Angle of attack','攻角'),value:5,unit:'°',group:'flow'},
    ],
    section:{label:'NACA 0012',length:'chord',speed:'velocity',direction_deg:'alpha',points:symmetricSection()},
    boundaries:[
      {id:'airfoil',label:tr('Airfoil','翼面'),detail:tr('Stationary, no slip. Finite trailing edge.','静止无滑移。保留有限厚度尾缘。')},
      {id:'farfield',label:tr('Far field','远场'),detail:tr('Free stream from +X toward +Y for positive incidence. Extent and prescription pending.','正攻角时来流速度从 +X 向 +Y 偏转。远场范围与条件待定。')},
      {id:'span',label:tr('Spanwise faces','展向面'),detail:tr('2D, single cell through depth, empty front and back.','二维剖面，厚度方向一层网格，前后设为 empty。')},
    ],
    targets:[
      {id:'Cl',label:tr('Lift · Cl','升力系数 Cl'),detail:tr('Normal to the incident flow, positive toward the upper surface.','垂直来流，朝上表面为正。')},
      {id:'Cd',label:tr('Drag · Cd','阻力系数 Cd'),detail:tr('Along the incident flow, normalized by dynamic pressure and reference area.','沿来流方向，用动压和参考面积归一化。')},
      {id:'Cp',label:tr('Surface · Cp','压力系数 Cp'),detail:tr('Upper and lower surface distributions versus x/c.','对比上、下表面随 x/c 的分布。')},
    ],
    questions:[
      tr('Confirm fluid properties, reference pressure, span and Reynolds number.','核对流体物性、参考压力、展向厚度和雷诺数。'),
      tr('Select far-field extent, turbulence assumptions and near-wall resolution.','选择远场范围、湍流假设和近壁分辨率。'),
    ],
    next_step:tr('Review this section and pending inputs before preparing a mesh.','先核对剖面与待定输入，再准备网格。'),
  }
}

export const rotorCitation='NASA TP-1337'
export const rotorSource='https://ntrs.nasa.gov/citations/19780025165'
export function rotorExamplePlan(tr=english){
  return {
    title:tr('Rotor 37 · Blade comparison','Rotor 37 · 叶型对比'),
    dimension:'3D',
    parameters:[
      {id:'blade_count',label:tr('Blades','叶片数'),value:36,unit:'',group:'geometry'},
      {id:'pitch',label:tr('Pitch','节距角'),value:10,unit:'°',group:'geometry'},
      {id:'tip_gap',label:tr('Nominal clearance','名义间隙'),value:.356,unit:'mm',group:'geometry'},
      {id:'rpm',label:tr('Speed','转速'),value:17188.7,unit:'rpm',group:'flow'},
      {id:'back_pressure',label:tr('Back pressure','背压'),value:null,unit:'Pa',group:'flow'},
    ],
    boundaries:[
      {id:'inlet',label:tr('Inlet','进口'),detail:tr('Review measured total pressure, total temperature and flow direction.','核对实测总压、总温和来流方向。')},
      {id:'outlet',label:tr('Outlet','出口'),detail:tr('Specify back pressure for each operating point.','各工况背压待定。')},
      {id:'periodic',label:tr('Passage','流道'),detail:tr('One pitch with rotational periodicity. Confirm hub and casing profiles.','单节距旋转周期边界，核对轮毂与机匣轮廓。')},
    ],
    targets:[
      {id:'reconstruction_tp1337',label:tr('Section source','剖面来源'),detail:rotorSource},
      {id:'reference_100',label:tr('Reference','基准'),detail:tr('Review a seven-section reconstruction at nominal speed.','按名义转速核对七站位近似重建。')},
      {id:'optimization',label:tr('Blade design','叶型设计'),detail:tr('Compare blade offsets at fixed speed before selecting design points.','在相同转速下比较叶型变化，筛选设计点。')},
      {id:'efficiency',label:tr('Efficiency','效率'),detail:tr('Evaluate total-to-total isentropic efficiency and pressure ratio at matched corrected flow.','在相同折合流量下核对总对总等熵效率与总压比。')},
    ],
    questions:[tr('Confirm test stations, clearance, inlet conditions and flow targets.','核对测量站位、间隙、进口条件及目标流量。')],
    next_step:tr('Review candidate sections against the reconstruction before any CAD or mesh work.','先对比候选叶型和重建参考，再准备建模与网格。'),
  }
}
